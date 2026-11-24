from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse

from nucleo.templatetags.inventario import campo

from .formularios import UbicacionFormulario
from .models import Ubicacion


@login_required
@permission_required('ubicaciones.view_ubicacion', raise_exception=True)
def dentro_de(request):
    """El desplegable «Dentro de» del formulario de una ubicación con las de la sede elegida: lo pide htmx al
    cambiar la sede (?sede=), con lo que estaba elegido (?padre=) y, al editar, la ubicación (?ubicacion=), que no
    sale en él ni lo que tiene dentro."""
    pk = request.GET.get('ubicacion', '')
    ubicacion = (Ubicacion.objects.filter(pk=pk).first() if pk.isdigit() else None) or Ubicacion()
    formulario = UbicacionFormulario(instance=ubicacion, initial={
        'sede': request.GET.get('sede') or None, 'padre': request.GET.get('padre') or None})
    return HttpResponse(campo(formulario['padre']))
