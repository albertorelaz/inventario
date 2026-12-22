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
- lo que no cabe en una petición (más de lectura.FILAS_AL_MOMENTO filas con datos o de MAX_BYTES_AL_MOMENTO), todo
  «Sobrescribir» y todo «Fusionar» de un Excel de varias hojas se revisa en segundo plano (lo decide
  segundo_plano.va_a_la_cola), y también lo que llega mientras otra importación está en marcha (proceso.Ocupada): la
  página enseña por dónde va (el panel de progreso, que se pide solo cada 2 s, con «Parar») y, al acabar, la revisión
  guardada (guardada.Revision), con «Volver a revisar» y su descarga. Si ha fallado o la han parado, lo dice. Mientras
  se importa en la cola, ninguna página escribe en la importación (su fila está bloqueada): lo miran por la tarea;
- al importar, lo mismo: lo que se ha revisado en segundo plano se importa en la cola (encola('importar') con la
  huella de la revisión que se vio; Sobrescribir, con su copia cifrada, en el proceso de tareas), y también lo que
  llega mientras otra importación está en marcha; lo demás, al momento, sin esperar a otra (si la hay, a la cola). Si
  en la cola falla o se interrumpe, «Volver a importar» (con la misma huella); si el inventario ha cambiado desde la
  revisión, se revisa otra vez;
- el resultado de una importación hecha: como mucho FILAS_DEL_RESULTADO filas por tipo y por hoja, y todo en su
  descarga (resultado_descargar);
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
from django.db import models
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_POST
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin

from nucleo import descargas
from nucleo.htmx import solo_la_tabla

from . import copia, excel, guardada, lectura, proceso, segundo_plano
from .lista import COLUMNAS, FiltroImportaciones, TablaImportaciones, filas, ligeras
from .models import Importacion, Tarea
from .paginas import filtros_fijos, fijos_de_la_lista
from .permisos import puede_auditar, puede_importar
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


def de_plantillas(usuario):
    """Las visibles que van por las plantillas: sin el software de las auditorías, que tiene sus propias páginas
    (vistas_auditoria.py) y no se revisa ni se importa por estas."""
    return visibles(usuario).exclude(entidad=Importacion.AUDITORIA)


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
            raise forms.ValidationError(f'Ocupa más de {lectura.en_mb(lectura.MAX_BYTES)} MB.')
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
                          or re.match(r'([a-z0-9-]+)_[0-9]{8}(?![0-9])', nombre))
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
        'n_plantillas': len(todas()), 'formulario': formulario, 'limites': limites(),
        'elegida': por_clave(formulario['plantilla'].value() or ''),
        'desde': desde, 'fijos': [(columnas[campo], texto) for campo, texto in fijos.items()],
        'dias_sin_importar': Importacion.DIAS_SIN_IMPORTAR, 'orden_hojas': orden_de_las_hojas(),
        'recientes': ligeras(visibles(request.user).select_related('usuario'))[:10],
        'puede_auditar': puede_auditar(request.user),
        # cómo funciona, en el panel de ayuda de la derecha (nucleo/inc/ayuda.html)
        'ayuda': {'clave': 'importar', 'titulo': 'Cómo se importa', 'plantilla': 'importacion/inc/ayuda.html'},
    }, status=estado)


def miles(n):
    """El número con el punto de los miles (50.000), como lo escribe la guía."""
    return f'{n:,}'.replace(',', '.')


def limites():
    """Lo que dice la página de lo que se revisa al momento y del máximo (los de lectura.py)."""
    return {'al_momento': lectura.FILAS_AL_MOMENTO, 'mb_al_momento': lectura.en_mb(lectura.MAX_BYTES_AL_MOMENTO),
            'max_filas': miles(lectura.MAX_FILAS), 'mb': lectura.en_mb(lectura.MAX_BYTES)}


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
    modo = Importacion.Modo.CAMBIOS if formulario.cleaned_data['cambios'] else Importacion.Modo.ALTAS
    try:
        # qué hojas tiene y si cabe en la petición, sin leerlo entero (con la hoja de los VRF, como lee_al_subir)
        with proceso.con_vrf(_marca_vrf(contenido, plantilla, request.user)):
            cabe, plantillas, otras = lectura.al_momento(contenido, plantilla)
        porque = segundo_plano.va_a_la_cola(Importacion(modo=modo, es_global=not plantilla and len(plantillas) > 1),
                                            cabe) if plantillas else ''
        if plantillas and not porque:       # al momento, como siempre
            hojas, otras = proceso.lee_al_subir(contenido, plantilla, request.user)
            plantillas = [h.plantilla for h in hojas]
    except lectura.FicheroInvalido as e:
        formulario.add_error('fichero', str(e))
        return _inicio(request, formulario, 400)
    if not plantillas:
        formulario.add_error('fichero', 'Ninguna hoja se llama como una plantilla'
                             + (f' (tiene: {", ".join(otras)})' if otras else '') + '. No cambies los nombres de las hojas.')
        return _inicio(request, formulario, 400)
    # en segundo plano, la entidad y si es global salen de las hojas que se reconocen; los pone al día la revisión
    importacion = Importacion.objects.create(fichero=os.path.basename(fichero.name)[:255], contenido=contenido,
                                             plantilla=plantilla, modo=modo, usuario=request.user,
                                             fijos=formulario.cleaned_data['fijos'],
                                             entidad=Importacion.entidad_de(p.clave for p in plantillas),
                                             es_global=not plantilla and len(plantillas) > 1,
                                             en_segundo_plano=bool(porque))
    if porque:
        segundo_plano.encola(importacion, Tarea.Tipo.REVISAR, request.user, porque=porque)
    return redirect(importacion)


def _marca_vrf(contenido, plantilla, usuario):
    """proceso.marca_vrf de lo que se sube, con los límites de la petición: de un fichero pequeño (lectura.pequeno),
    mirando si la hoja de los VRF tiene filas; de uno que va a la cola por grande, sin abrirlo, por el nombre de sus
    hojas (lectura.nombres_de_hojas: la revisión en la cola lo mira entero)."""
    if plantilla or lectura.pequeno(contenido):
        return proceso.marca_vrf(contenido, plantilla, usuario)[0]
    from nucleo.ajustes import usa_vrf
    from red.models import VRF

    from .automaticas import paginas, plantilla_de
    from .valores import clave
    if usa_vrf() or not proceso.puede_marcar_vrf(usuario):
        return False
    return clave(plantilla_de(VRF, paginas()[VRF]).hoja) in {clave(n) for n in lectura.nombres_de_hojas(contenido)}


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


# lo que dicen las páginas que escriben en una importación mientras se importa en la cola
SE_IMPORTA = 'Se está importando: espera a que acabe o páralo.'
LATIDO = 60         # segundos sin que el proceso de tareas apunte por dónde va: «no responde»


def ultima_tarea(importacion):
    """La tarea de la cola de esa importación que enseña su página: la activa (la que está en marcha antes que la que
    espera detrás, como lista.ligeras) o, si no hay ninguna, la última; o None."""
    activa = models.Case(models.When(estado=Tarea.Estado.EN_MARCHA, then=0), models.When(estado=Tarea.Estado.EN_COLA,
                                                                                          then=1), default=2)
    en_orden = models.Case(models.When(estado__in=Tarea.ACTIVAS, then='pedida'))
    return (Tarea.objects.filter(importacion_id=importacion.pk)
            .order_by(activa, en_orden.asc(), '-pedida', '-pk').first())


def progreso_de(importacion, tarea):
    """Lo que pinta el panel de progreso (inc/progreso.html) de una tarea activa: por qué está en segundo plano, su
    puesto en la cola, si hay un proceso que la atienda y si responde."""
    ctx = {'importacion': importacion, 'tarea': tarea,
           'porque': (tarea.datos or {}).get('porque') or segundo_plano.va_a_la_cola(importacion, True)
           or segundo_plano.YA}
    if tarea.estado == Tarea.Estado.EN_COLA:
        ctx['puesto'] = Tarea.objects.filter(estado=Tarea.Estado.EN_COLA).filter(
            models.Q(pedida__lt=tarea.pedida) | models.Q(pedida=tarea.pedida, pk__lt=tarea.pk)).count() + 1
        ctx['sin_trabajador'] = not segundo_plano.trabajador_en_marcha()
    elif tarea.latido and (timezone.now() - tarea.latido).total_seconds() > LATIDO:
        ctx['sin_latido'] = max(1, int((timezone.now() - tarea.latido).total_seconds() // 60))
    return ctx


def _a_la_cola(request, importacion, porque, **campos):
    """La manda a revisar en segundo plano (lo revisado antes ya no vale: se vacía, con lo que se diga en campos)."""
    Importacion.objects.filter(pk=importacion.pk).update(revision={}, revisada=None, errores_excel=b'', **campos)
    return segundo_plano.encola(importacion, Tarea.Tipo.REVISAR, request.user, porque=porque)


@quien_importa
def revision(request, pk):
    importacion = get_object_or_404(visibles(request.user).select_related('usuario').defer('errores_excel'), pk=pk)
    if importacion.es_auditoria:        # la suya (a la que lleva también el motivo de su historial)
        return redirect(importacion)
    contexto = {'titulo': f'Importar «{importacion.fichero}»', 'menu_clave': 'importacion', 'importacion': importacion}
    # antes de revisar: al sobrescribir, la revisión vacía el inventario (y lo deshace)
    contexto['eleccion'] = eleccion(request, importacion)
    if importacion.estado == Importacion.Estado.COMPROBADA and solo_admin(request, importacion):
        contexto['error'] = SOLO_ADMIN_REVISA
    elif importacion.estado == Importacion.Estado.HECHA:
        contexto['hojas_resultado'] = resultado_en_la_pagina(importacion.resultado or {})
        if importacion.en_segundo_plano:    # lo que la página dice al importar al momento (messages), aquí
            contexto['hecho'] = lo_hecho(importacion.resultado or {}, importacion.modo == Importacion.Modo.SOBRESCRIBIR)
    elif importacion.estado == Importacion.Estado.COMPROBADA:
        tarea = ultima_tarea(importacion)
        porque = '' if tarea is not None else segundo_plano.va_a_la_cola(importacion)
        if porque:              # una de antes, o cambiada por otro camino: no se revisa al momento
            tarea = _a_la_cola(request, importacion, porque)
        if tarea is not None and tarea.activa:
            contexto.update(progreso_de(importacion, tarea))
        elif importacion.en_segundo_plano:
            _guardada(contexto, importacion, tarea)
        else:
            try:
                contexto['analisis'] = analisis = proceso.analiza(bytes(importacion.contenido), request.user,
                                                                 importacion.plantilla, importacion.modo,
                                                                 importacion.ignoradas, importacion.fijos, espera=False)
                contexto['huella'] = analisis.huella()
            except lectura.FicheroInvalido as e:
                contexto['error'] = str(e)
            except proceso.Ocupada:     # no espera: se cortaría a los 60 s
                importacion.en_segundo_plano = True
                contexto.update(progreso_de(importacion, _a_la_cola(request, importacion, segundo_plano.OCUPADA,
                                                                    en_segundo_plano=True)))
    return render(request, 'importacion/revision.html', contexto)


def _guardada(contexto, importacion, tarea):
    """Lo que enseña la página de una importación en segundo plano sin nada en marcha: cómo acabó la última tarea, si no
    fue bien, y la revisión guardada (o por qué no se puede importar)."""
    if tarea is not None and tarea.estado in (Tarea.Estado.FALLIDA, Tarea.Estado.INTERRUMPIDA, Tarea.Estado.PARADA):
        contexto['tarea_acabada'] = tarea
        if tarea.tipo == Tarea.Tipo.IMPORTAR and tarea.estado != Tarea.Estado.PARADA:
            contexto['volver_a_importar'] = {'huella': (tarea.datos or {}).get('huella', ''),
                                             'sobrescribe': importacion.modo == Importacion.Modo.SOBRESCRIBIR,
                                             'confirmacion': CONFIRMACION}
    revision = importacion.revision or {}
    if 'error' in revision:
        contexto['error'] = revision['error']
    elif revision:
        contexto['analisis'] = analisis = guardada.Revision(revision)
        contexto['huella'] = analisis.huella()
        contexto['revisada'] = importacion.revisada
    elif 'tarea_acabada' not in contexto:
        contexto['sin_revisar'] = True


@quien_importa
def progreso(request, pk):
    """El panel de progreso de su tarea (lo pide la página cada 2 s). Si ya no hay nada en marcha, HX-Refresh: la página
    se vuelve a cargar, con lo que ha salido."""
    importacion = get_object_or_404(de_plantillas(request.user).defer(*Importacion.PESADOS), pk=pk)
    if solo_admin(request, importacion):
        raise PermissionDenied(SOLO_ADMIN_REVISA)
    tarea = ultima_tarea(importacion)
    if importacion.estado != Importacion.Estado.COMPROBADA or tarea is None or not tarea.activa:
        respuesta = HttpResponse('')
        respuesta['HX-Refresh'] = 'true'
        return respuesta
    return render(request, 'importacion/inc/progreso.html', progreso_de(importacion, tarea))


@quien_importa
@require_POST
def revisar(request, pk):
    """Vuelve a revisarla en segundo plano (la revisión guardada sigue valiendo hasta que acabe la nueva)."""
    importacion = get_object_or_404(de_plantillas(request.user).defer(*Importacion.PESADOS), pk=pk,
                                    estado=Importacion.Estado.COMPROBADA)
    if solo_admin(request, importacion):
        raise PermissionDenied(SOLO_ADMIN_REVISA)
    if segundo_plano.importando(importacion):
        messages.warning(request, SE_IMPORTA)
        return redirect(importacion)
    porque = porque_va(importacion, True) or segundo_plano.YA
    segundo_plano.encola(importacion, Tarea.Tipo.REVISAR, request.user, porque=porque)
    return redirect(importacion)


@quien_importa
@require_POST
def parar(request, pk):
    """Para sus tareas activas (la que está en marcha y la que espera detrás): la que aún está en cola no llega a
    empezar («Parada»); a la que está en marcha se le pide al proceso que la atiende (lo deshace todo). Las dos llevan
    la marca de parar: la que empezara entre tanto se para nada más empezar."""
    importacion = get_object_or_404(de_plantillas(request.user).defer(*Importacion.PESADOS), pk=pk)
    tareas = Tarea.objects.filter(importacion_id=importacion.pk)
    if not tareas.filter(estado__in=Tarea.ACTIVAS).update(parar=True):
        messages.info(request, 'No hay nada en marcha que parar.')
        return redirect(importacion)
    tareas.filter(estado=Tarea.Estado.EN_COLA).update(estado=Tarea.Estado.PARADA, terminada=timezone.now(),
                                                      error=segundo_plano.PARADA_ANTES)
    if tareas.filter(estado=Tarea.Estado.EN_MARCHA).exists():
        messages.info(request, 'Se está parando: no se guardará nada de lo que llevaba.')
    else:
        messages.success(request, segundo_plano.PARADA_ANTES)
    return redirect(importacion)


@quien_importa
@require_POST
def modo(request, pk):
    """El modo de una importación sin importar, elegido en la revisión: «Solo altas», «Altas y cambios» («Fusionar»,
    en un Excel de varias hojas) o «Sobrescribir» (solo un superusuario y en un Excel de varias hojas). La revisión se
    vuelve a hacer con él: en segundo plano si ya lo estaba o si ahora tiene que estarlo (Fusionar o Sobrescribir un
    Excel de varias hojas)."""
    importacion = get_object_or_404(de_plantillas(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    modo = request.POST.get('modo', '')
    if modo not in Importacion.MODOS_DE_PLANTILLA:
        return HttpResponse('Modo desconocido.', status=400)
    if modo == Importacion.Modo.SOBRESCRIBIR and not (importacion.es_global and request.user.is_superuser):
        raise PermissionDenied('Sobrescribir el inventario solo lo puede hacer un administrador, con un Excel de varias '
                               'hojas.')
    if segundo_plano.importando(importacion):
        messages.warning(request, SE_IMPORTA)
        return redirect(importacion)
    importacion.modo = modo
    _guarda_y_revisa(request, importacion, 'modo')
    return redirect(importacion)


def _guarda_y_revisa(request, importacion, campo):
    """Guarda lo elegido en la revisión (el modo o las cabeceras ignoradas) y, si va por la cola (ya lo estaba, o ahora
    tiene que estarlo), vacía la revisión guardada y pide otra: lo revisado ya no vale (y si había una importación en
    la cola, se para)."""
    importacion.save(update_fields=[campo])
    if porque := porque_va(importacion):
        _a_la_cola(request, importacion, porque, en_segundo_plano=True)


def porque_va(importacion, al_momento=None):
    """segundo_plano.va_a_la_cola; de una que ya está en la cola por grande, que lo es (lo dijo al encolarla)."""
    porque = segundo_plano.va_a_la_cola(importacion, al_momento)
    if porque == segundo_plano.YA and (ultima := ultima_tarea(importacion)) is not None:
        if (ultima.datos or {}).get('porque') == segundo_plano.GRANDE:
            return segundo_plano.GRANDE
    return porque


# lo que dice la página al mandar a la cola una importación que iba al momento: otra está en marcha (proceso.Ocupada)
OCUPADA_AL_IMPORTAR = 'Hay otra importación en marcha: esta se importa en cuanto acabe.'
SE_REVISA = 'Se está revisando: espera a que acabe para importar.'


@quien_importa
@require_POST
def importar(request, pk):
    """Importa lo revisado: en la cola, si se ha revisado en segundo plano (lo grande, todo «Sobrescribir» y todo
    «Fusionar» de un Excel de varias hojas) o si al momento choca con otra importación en marcha (Ocupada: no espera,
    se cortaría a los 60 s); si no, al momento, como siempre. La pide quien pulsa Importar, con la huella de la revisión
    que ha visto (si con su cuenta no sale lo mismo, Cambiada, y se revisa otra vez)."""
    importacion = get_object_or_404(de_plantillas(request.user).defer('errores_excel', 'revision'), pk=pk)
    sobrescribe = importacion.modo == Importacion.Modo.SOBRESCRIBIR
    huella = request.POST.get('huella', '')
    if sobrescribe:
        if not request.user.is_superuser:
            raise PermissionDenied('Sobrescribir el inventario solo lo puede hacer un administrador.')
        if not confirmado(request.POST.get('confirmacion', '')):
            messages.error(request, f'Para sobrescribir, escribe {CONFIRMACION} en la casilla de la confirmación. No se '
                                    'ha borrado ni importado nada.')
            return redirect(importacion)
    if importacion.estado != Importacion.Estado.COMPROBADA:
        messages.error(request, proceso.por_que_no(None))
        return redirect(importacion)
    if porque := (segundo_plano.YA if importacion.en_segundo_plano else segundo_plano.va_a_la_cola(importacion, True)):
        return _importa_en_la_cola(request, importacion, huella, porque)
    try:
        resultado = proceso.importa(importacion, request.user, huella, espera=False)
    except proceso.Ocupada:         # no espera: a la cola, con lo que ha visto
        messages.info(request, OCUPADA_AL_IMPORTAR)
        segundo_plano.encola(importacion, Tarea.Tipo.IMPORTAR, request.user, huella=huella, porque=OCUPADA_AL_IMPORTAR)
        return redirect(importacion)
    except proceso.Cambiada as e:
        messages.warning(request, proceso.por_que_no(e))
        return redirect(importacion)
    except (copia.SinCopia, lectura.FicheroInvalido, proceso.NoImportada) as e:
        messages.error(request, proceso.por_que_no(e))
        return redirect(importacion)
    if resultado is None:
        messages.error(request, proceso.por_que_no(None))
        return redirect(importacion)
    messages.success(request, lo_hecho(resultado, sobrescribe))
    return redirect(importacion)


def _importa_en_la_cola(request, importacion, huella, porque):
    """La manda a importar en la cola con la huella de lo que se ha visto (la de la revisión guardada). Antes, lo que
    la web ya sabe que no puede ser: que se esté revisando (lo revisado va a cambiar) o, al sobrescribir, que falte lo
    de la copia cifrada (el trabajo lo vuelve a mirar: SinCopia)."""
    if segundo_plano.importando(importacion):
        return redirect(importacion)            # ya se está importando (dos clics)
    if Tarea.objects.filter(importacion_id=importacion.pk, tipo=Tarea.Tipo.REVISAR,
                            estado__in=Tarea.ACTIVAS).exists():
        messages.warning(request, SE_REVISA)
        return redirect(importacion)
    if importacion.modo == Importacion.Modo.SOBRESCRIBIR and (falta := copia.falta()):
        messages.error(request, proceso.por_que_no(copia.SinCopia(falta)))
        return redirect(importacion)
    segundo_plano.encola(importacion, Tarea.Tipo.IMPORTAR, request.user, huella=huella,
                         porque=porque_va(importacion, True) or porque)
    return redirect(importacion)


def lo_hecho(resultado, sobrescribe=False):
    """Lo que se ha importado, en una frase (lo que dice la página al acabar): las altas, los cambios, lo que completa,
    las filas con errores y, al sobrescribir, lo borrado y la copia cifrada."""
    n, c, k = resultado.get('creadas', 0), resultado.get('cambiadas', 0), resultado.get('completadas', 0)
    vrf = ' Se ha marcado «Usa VRF» en Ajustes: el fichero traía VRFs.' if resultado.get('usa_vrf') else ''
    if sobrescribe:
        b = sum(n for _, n in resultado.get('borradas', ()))
        return (f'Sobrescrito: se han borrado {b} fila{"s" if b != 1 else ""} del inventario y se han importado {n} '
                f'alta{"s" if n != 1 else ""}. La copia cifrada de antes: {resultado.get("copia", "")}.' + vrf)
    e = resultado.get('errores', 0)
    return (f'Importado: {n} alta{"s" if n != 1 else ""}'
            + (f' y {c} cambio{"s" if c != 1 else ""}' if c else '')
            + (f' ({k} fila{"s" if k != 1 else ""} completa{"n" if k != 1 else ""} lo nuevo)' if k else '')
            + '.'
            + (f' {e} fila{"s" if e != 1 else ""} con errores no se importaron.' if e else '')
            + vrf)


FILAS_DEL_RESULTADO = 200       # en la página, por tipo (altas, cambios, completas, errores) y por hoja
DEL_RESULTADO = (('creadas', 'Alta'), ('cambiadas', 'Cambio'), ('completadas', 'Completa'), ('errores', 'Error'))


def resultado_en_la_pagina(resultado):
    """Las hojas del resultado como las enseña la página: de cada tipo, como mucho FILAS_DEL_RESULTADO filas, y
    cuántas más hay (mas_<tipo>: están en la descarga del resultado)."""
    hojas = []
    for h in resultado.get('hojas', ()):
        hoja = {'hoja': h.get('hoja', ''), 'existentes': h.get('existentes', 0)}
        for clave, _ in DEL_RESULTADO:
            todas_ = h.get(clave) or []
            hoja[clave], hoja[f'mas_{clave}'] = todas_[:FILAS_DEL_RESULTADO], max(0, len(todas_) - FILAS_DEL_RESULTADO)
        hoja['nada'] = not any(h.get(clave) for clave, _ in DEL_RESULTADO)
        hoja['mas'] = sum(hoja[f'mas_{clave}'] for clave, _ in DEL_RESULTADO)
        hojas.append(hoja)
    return hojas


@quien_importa
def resultado_descargar(request, pk):
    """El resultado de una importación hecha en CSV o Excel (?formato=csv|xlsx): de cada hoja, sus altas, sus cambios
    (con lo que cambió), lo que completa y sus errores (con el motivo), también lo que no cabe en la página."""
    importacion = get_object_or_404(de_plantillas(request.user).defer(*Importacion.PESADOS), pk=pk,
                                    estado=Importacion.Estado.HECHA)

    def filas_():
        for h in (importacion.resultado or {}).get('hojas', ()):
            for clave, que in DEL_RESULTADO:
                for f in h.get(clave) or ():
                    detalle = f.get('motivo', '') if clave == 'errores' else '\n'.join(f.get('cambios') or ())
                    yield [h.get('hoja', ''), f.get('fila'), f.get('texto', ''), que, detalle]
    nombre = f'resultado {os.path.splitext(importacion.fichero)[0]}'
    return descargas.descarga(nombre, REVISION_COLUMNAS, filas_(), request.GET.get('formato', 'xlsx'))


MAX_IGNORADAS = 200         # cabeceras marcadas «Ignorar» en una hoja (una hoja no tiene tantas columnas)


@quien_importa
@require_POST
def ignorar(request, pk):
    """Las cabeceras de una hoja que no son de la plantilla y se marcan «Ignorar» en la revisión: se guardan con la
    importación (las demás de la hoja dejan de estarlo) y la revisión se vuelve a hacer con ellas."""
    importacion = get_object_or_404(de_plantillas(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    hoja = request.POST.get('hoja', '')[:100]
    marcadas = sorted({c[:255] for c in request.POST.getlist('ignorar') if c.strip()})[:MAX_IGNORADAS]
    ignoradas = {k: v for k, v in (importacion.ignoradas or {}).items() if k != hoja}
    if hoja and marcadas:
        ignoradas[hoja] = marcadas
    if segundo_plano.importando(importacion):
        messages.warning(request, SE_IMPORTA)
        return redirect(importacion)
    importacion.ignoradas = ignoradas
    _guarda_y_revisa(request, importacion, 'ignoradas')
    return redirect(importacion)


@quien_importa
@require_POST
def descartar(request, pk):
    importacion = get_object_or_404(visibles(request.user).defer(*Importacion.PESADOS), pk=pk)
    if importacion.estado == Importacion.Estado.COMPROBADA and segundo_plano.importando(importacion):
        messages.warning(request, SE_IMPORTA)
        return redirect(importacion)
    if importacion.estado == Importacion.Estado.COMPROBADA:
        # y para lo suyo que esté en la cola o revisándose; si se ha importado mientras tanto, no
        if importacion.descarta():
            messages.success(request, f'Descartado «{importacion.fichero}»: no se ha importado nada.')
        elif (Importacion.objects.filter(pk=importacion.pk).values_list('estado', flat=True).first()
              == Importacion.Estado.HECHA):
            # se ha importado entretanto: ya no se descarta
            messages.warning(request, proceso.por_que_no(None))
            return redirect(importacion)
        else:
            # la ha descartado otra petición (un doble clic, otra pestaña, la limpieza diaria)
            messages.info(request, f'«{importacion.fichero}» ya estaba descartado: no se ha importado nada.')
    return redirect('importacion:auditoria' if importacion.es_auditoria else 'importacion:inicio')


ERRORES_OCUPADA = 'Hay otra importación en marcha: vuelve a descargar el Excel de los errores cuando acabe.'


@quien_importa
def errores(request, pk):
    importacion = get_object_or_404(de_plantillas(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    if solo_admin(request, importacion):
        raise PermissionDenied(SOLO_ADMIN_REVISA)
    nombre = f'errores_{os.path.splitext(importacion.fichero)[0]}.xlsx'
    if importacion.en_segundo_plano:        # el de la revisión guardada, tal cual: sin volver a revisar
        if not importacion.errores_excel:
            raise Http404('No hay filas con errores en la revisión guardada.')
        return _descarga(bytes(importacion.errores_excel), nombre)
    try:
        analisis = proceso.analiza(bytes(importacion.contenido), request.user, importacion.plantilla,
                                   importacion.modo, importacion.ignoradas, importacion.fijos, espera=False)
    except lectura.FicheroInvalido:
        raise Http404('No se puede leer el fichero.') from None
    except proceso.Ocupada:         # no espera: se cortaría a los 60 s
        messages.warning(request, ERRORES_OCUPADA)
        return redirect(importacion)
    return _descarga(excel.errores(analisis), nombre)


REVISION_COLUMNAS = ['Hoja', 'Fila', 'Qué', 'Resultado', 'Detalle']


@quien_importa
def revision_descargar(request, pk):
    """La revisión guardada en CSV o Excel (?formato=csv|xlsx): las filas que dicen algo de cada hoja (errores, avisos,
    cambios), también las que no caben en la página."""
    importacion = get_object_or_404(de_plantillas(request.user).defer('contenido', 'errores_excel'), pk=pk,
                                    estado=Importacion.Estado.COMPROBADA)
    if solo_admin(request, importacion):
        raise PermissionDenied(SOLO_ADMIN_REVISA)
    if not importacion.revision or 'error' in importacion.revision:
        raise Http404('No hay una revisión guardada.')
    revision = guardada.Revision(importacion.revision)

    def filas_():
        for h in revision.hojas:
            for dic in filter(guardada.dice_algo, h.guardadas):
                f = guardada.fila(h.titulo, dic)
                detalle = [*(str(c) for c in f.cambios), *f.errores, *f.avisos]
                if f.existente is not None:
                    detalle.insert(0, f'{f.existente} ({f.por})' if f.por else str(f.existente))
                yield [h.titulo, f.numero, f.texto, f.estado_texto, '\n'.join(detalle)]
    nombre = f'revision {os.path.splitext(importacion.fichero)[0]}'
    return descargas.descarga(nombre, REVISION_COLUMNAS, filas_(), request.GET.get('formato', 'xlsx'))


@method_decorator(quien_importa, name='dispatch')
class Lista(SingleTableMixin, FilterView):
    """Las importaciones que puede ver (las suyas; un superusuario, todas), con sus filtros."""
    template_name = 'importacion/lista.html'
    table_class = TablaImportaciones
    filterset_class = FiltroImportaciones
    paginate_by = None          # pagina la tabla (si no, cuenta las filas dos veces)
    table_pagination = {'per_page': 50}

    def get_queryset(self):
        return ligeras(visibles(self.request.user).select_related('usuario'))

    def get_template_names(self):
        # al filtrar, htmx pide solo la tabla (al volver atrás, la página entera: nucleo/htmx.py)
        return ['nucleo/inc/tabla.html'] if solo_la_tabla(self.request) else [self.template_name]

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
