from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse

from nucleo.filtros import un_id
from nucleo.htmx import dato, prefijo_de
from nucleo.templatetags.inventario import campo

from .formularios import UbicacionFormulario
from .models import Ubicacion


@login_required
@permission_required('ubicaciones.view_ubicacion', raise_exception=True)
def dentro_de(request):
    """El desplegable «Dentro de» del formulario de una ubicación con las de la sede elegida: lo pide htmx al
    cambiar la sede (?sede=), con lo que estaba elegido (?padre=) y, al editar, la ubicación (?ubicacion=), que no
    sale en él ni lo que tiene dentro. En la ventana de crear al vuelo, los campos llegan con su prefijo
    (?prefijo=ventana, nucleo/htmx.py)."""
    p = prefijo_de(request)
    pk = request.GET.get('ubicacion', '')
    ubicacion = (Ubicacion.objects.filter(pk=pk).first() if un_id(pk) is not None else None) or Ubicacion()
    formulario = UbicacionFormulario(instance=ubicacion, prefix=p, initial={
        'sede': dato(request, 'sede', p) or None, 'padre': dato(request, 'padre', p) or None})
    return HttpResponse(campo(formulario['padre']))
