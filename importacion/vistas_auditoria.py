"""
Las páginas del software de una auditoría (Administración → Software de la auditoría; auditoria.py dice qué hace):
subir el fichero con el día de la auditoría, ver lo que se haría en cada máquina antes de guardar nada (y descargarlo
entero) e importarlo. Se sube y se guarda como una Importacion más (entidad AUDITORIA: sale en la lista de
importaciones y se descarta como las demás), pero no va por las plantillas ni por la cola: se revisa y se importa en la
petición, con un máximo de filas (auditoria.MAX_FILAS_WEB; lo más grande, con la orden importa_auditoria).
Quién: quien puede importar y cambiar el software instalado de las máquinas (permisos.puede_auditar); dar de alta en el
catálogo lo que no está pide además poder dar de alta software (como al importarlo con su plantilla). Cada uno ve las
suyas; un superusuario, todas (vistas.visibles).
"""
import io
import logging
import os
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, OperationalError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from nucleo import descargas

from . import auditoria, lectura, proceso
from .lista import ligeras
from .models import Importacion
from .permisos import puede_auditar
from .vistas import miles, visibles

registro = logging.getLogger(__name__)

EN_LA_PAGINA = 20           # de cada cosa de una máquina, los nombres que enseña la página (todos, en la descarga)
MAQUINAS_EN_LA_PAGINA = 200
FILAS_EN_LA_PAGINA = 200    # las filas con errores y las máquinas que no están


def quien_audita(vista):
    """Solo quien puede importar el software de una auditoría (permisos.puede_auditar)."""
    @login_required
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not puede_auditar(request.user):
            raise PermissionDenied('Para importar el software de una auditoría hace falta poder importar y poder dar '
                                   'de alta, cambiar y quitar el software instalado de las máquinas.')
        return vista(request, *args, **kwargs)
    return envoltura


def puede_dar_de_alta(usuario):
    return usuario.has_perm('aplicaciones.add_software')


class AuditoriaFormulario(forms.Form):
    fichero = forms.FileField(
        label='Fichero de la auditoría (CSV o Excel .xlsx)',
        widget=forms.ClearableFileInput(attrs={'accept': '.csv,.xlsx', 'class': 'form-control'}))
    fecha = forms.DateField(
        label='Día de la auditoría',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d'),
        help_text='El día en que se sacó el fichero: es el «Desde» de lo que se apunta y su «Última vez visto».')

    def clean_fichero(self):
        fichero = self.cleaned_data['fichero']
        if not fichero.name.lower().endswith(('.csv', '.xlsx')):
            raise forms.ValidationError('Tiene que ser un CSV o un Excel .xlsx.')
        if fichero.size > lectura.MAX_BYTES:
            raise forms.ValidationError(f'Ocupa más de {lectura.en_mb(lectura.MAX_BYTES)} MB: impórtalo en el servidor '
                                        'con la orden importa_auditoria.')
        return fichero

    def clean_fecha(self):
        fecha = self.cleaned_data['fecha']
        if fecha > timezone.localdate():
            raise forms.ValidationError('Es un día que aún no ha llegado.')
        return fecha


def _pagina(request, formulario, estado=200):
    Importacion.descarta_antiguas()
    recientes = ligeras(visibles(request.user).filter(entidad=Importacion.AUDITORIA).select_related('usuario'))[:10]
    return render(request, 'importacion/auditoria.html', {
        'titulo': 'Software de la auditoría', 'menu_clave': 'importacion.auditoria', 'formulario': formulario,
        'recientes': recientes, 'cabecera': ';'.join(auditoria.CABECERAS), 'max_filas': miles(auditoria.MAX_FILAS_WEB),
        'mb': lectura.en_mb(lectura.MAX_BYTES), 'mb_orden': lectura.en_mb(lectura.MAX_BYTES_GRANDE),
        'dias_sin_importar': Importacion.DIAS_SIN_IMPORTAR,
    }, status=estado)


@quien_audita
def inicio(request):
    """La página para subir el fichero (GET) y la subida (POST): lo lee entero (si no se puede leer, si su cabecera no
    es la de la auditoría o si pasa de los límites, lo dice aquí), lo guarda y lleva a su revisión."""
    if request.method != 'POST':
        return _pagina(request, AuditoriaFormulario(initial={'fecha': timezone.localdate()}))
    formulario = AuditoriaFormulario(request.POST, request.FILES)
    if not formulario.is_valid():
        return _pagina(request, formulario, 400)
    fichero = formulario.cleaned_data['fichero']
    contenido = fichero.read()
    try:
        auditoria.lee(io.BytesIO(contenido), fichero.name)
    except lectura.FicheroInvalido as e:
        formulario.add_error('fichero', str(e))
        return _pagina(request, formulario, 400)
    importacion = Importacion.objects.create(
        fichero=os.path.basename(fichero.name)[:255], contenido=contenido, usuario=request.user,
        entidad=Importacion.AUDITORIA, modo=Importacion.Modo.REEMPLAZAR,
        fecha_auditoria=formulario.cleaned_data['fecha'])
    return redirect(importacion)


def _suya(request, pk, **filtro):
    return get_object_or_404(visibles(request.user).select_related('usuario').defer('errores_excel', 'revision'),
                             pk=pk, entidad=Importacion.AUDITORIA, **filtro)


@quien_audita
def revision(request, pk):
    """Lo que se haría en cada máquina, sin guardar nada (o, ya importada, lo que se hizo)."""
    importacion = _suya(request, pk)
    contexto = {'titulo': f'Software de la auditoría «{importacion.fichero}»', 'menu_clave': 'importacion.auditoria',
                'importacion': importacion, 'en_la_pagina': EN_LA_PAGINA}
    if importacion.estado == Importacion.Estado.HECHA:
        contexto['hecha'] = hecha = (importacion.resultado or {}).get('auditoria', {})
        contexto['lo_hecho'] = auditoria.lo_hecho(importacion.resultado or {})
        contexto['maquinas_hechas'] = hecha.get('maquinas', [])[:MAQUINAS_EN_LA_PAGINA]
    elif importacion.estado == Importacion.Estado.COMPROBADA:
        try:
            r = auditoria.revisa_fichero(io.BytesIO(bytes(importacion.contenido)), importacion.fichero,
                                         importacion.fecha_auditoria)
        except lectura.FicheroInvalido as e:
            contexto['error'] = str(e)
        else:
            maquinas = auditoria.por_maquina(r, EN_LA_PAGINA)
            contexto.update({
                'r': r, 'huella': r.huella(), 'resumen': auditoria.resumen(r),
                'maquinas': maquinas[:MAQUINAS_EN_LA_PAGINA],
                'mas_maquinas': max(0, len(maquinas) - MAQUINAS_EN_LA_PAGINA),
                'no_estan': r.no_estan[:FILAS_EN_LA_PAGINA], 'retiradas': r.retiradas[:FILAS_EN_LA_PAGINA],
                'malas': r.leido.malas[:FILAS_EN_LA_PAGINA], 'motivos_malas': auditoria.contadas(r.leido.malas),
                'sin_permiso': any(p.altas for p in r.planes) and not puede_dar_de_alta(request.user),
                'sin_altas': auditoria.SIN_ALTAS,
            })
    return render(request, 'importacion/auditoria_revision.html', contexto)


OCUPADA = 'Hay otra importación en marcha: vuelve a importarlo cuando acabe. No se ha importado nada.'
CHOCA = ('No se ha podido guardar: chocaba con otro cambio del software de estas máquinas que se guardaba a la vez '
         '(una lectura SNMP, otra persona). No se ha importado nada: vuelve a intentarlo.')


@quien_audita
@require_POST
def importar(request, pk):
    """Lo importa, si sale lo mismo que se ha visto en la revisión (su huella): en la petición y sin esperar a otra
    importación en marcha (se cortaría a los 60 s)."""
    importacion = _suya(request, pk)
    try:
        hecho = auditoria.importa(importacion, request.POST.get('huella', ''), espera=False,
                                  puede_dar_de_alta=puede_dar_de_alta(request.user))
    except proceso.Ocupada:
        messages.warning(request, OCUPADA)
        return redirect(importacion)
    except proceso.Cambiada as e:
        messages.warning(request, proceso.por_que_no(e))
        return redirect(importacion)
    except (PermissionDenied, lectura.FicheroInvalido) as e:
        messages.error(request, proceso.por_que_no(e))
        return redirect(importacion)
    except (IntegrityError, OperationalError):
        # dos que escriben a la vez el software de la misma máquina (el bloqueo mutuo lo resuelve PostgreSQL parando
        # uno): todo se ha deshecho
        registro.warning('No se ha podido importar la auditoría %s', importacion.pk, exc_info=True)
        messages.error(request, CHOCA)
        return redirect(importacion)
    if hecho is None:
        messages.error(request, proceso.por_que_no(None))
        return redirect(importacion)
    importacion.refresh_from_db(fields=['resultado'])
    messages.success(request, auditoria.lo_hecho(importacion.resultado))
    return redirect(importacion)


COLUMNAS = ['Máquina', 'Qué', 'Software', 'Detalle']


@quien_audita
def descargar(request, pk):
    """En CSV o Excel (?formato=csv|xlsx): sin importar, lo que se haría con cada programa de cada máquina, las
    máquinas que no están y las filas con errores (lo que no cabe en la página); importada, lo que se hizo en cada
    máquina y lo que no se importó."""
    importacion = _suya(request, pk, estado__in=[Importacion.Estado.COMPROBADA, Importacion.Estado.HECHA])
    nombre = f'auditoria {os.path.splitext(importacion.fichero)[0]}'
    if importacion.estado == Importacion.Estado.HECHA:
        filas = auditoria.detalle_hecho(importacion.resultado or {})
    else:
        try:
            r = auditoria.revisa_fichero(io.BytesIO(bytes(importacion.contenido)), importacion.fichero,
                                         importacion.fecha_auditoria)
        except lectura.FicheroInvalido as e:
            messages.error(request, str(e))
            return redirect(importacion)
        filas = auditoria.detalle(r)
    return descargas.descarga(nombre, COLUMNAS, ([*f] for f in filas), request.GET.get('formato', 'xlsx'))
