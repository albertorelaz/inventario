"""
Ajustes → Exportar a Nagios: la página (qué se vigila y qué no va) y la descarga del .zip, con el servidor de Nagios
si está en el inventario (para los padres): se guarda en los Ajustes al descargar y la página lo trae puesto la vez
siguiente. Lo que se ha quitado en «Elegir qué va a Nagios» (ventana.py) vale para todas las descargas. La descarga va por POST, con el token CSRF: otra web no puede hacer que
el navegador de quien ha entrado la descargue. Cada descarga se apunta en el registro de la aplicación (logger
«nucleo.auditoria»): quién, desde qué IP, con qué servidor y cuántos equipos, webs y servicios lleva.
"""
import logging

from django import forms
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_GET, require_POST

from maquinas.models import Maquina
from nucleo.acceso import ip_cliente
from nucleo.models import Ajustes

from . import PERMISOS, escribe, inventario
from .eleccion import Eleccion
from .ventana import cuentas

registro = logging.getLogger('nucleo.auditoria')
TITULO = 'Exportar a Nagios'


class NagiosFormulario(forms.Form):
    servidor = forms.ModelChoiceField(
        Maquina.objects.none(), required=False, label='servidor de Nagios', empty_label='No está en el inventario',
        help_text=('La máquina donde está Nagios, si está en el inventario: con ella se sabe por dónde llega a cada '
                   'switch, router y cortafuegos (sus «padres» en Nagios). Sin ella, los equipos de red van sin '
                   'padres; los demás, con los suyos.'),
        error_messages={'invalid_choice': 'Esa máquina no es un servidor del inventario.'})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields['servidor']
        campo.queryset = (Maquina.objects.exclude(Maquina.RETIRADOS).filter(categoria__tipo='servidor')
                          .select_related('ip_principal').order_by('nombre', 'pk'))
        campo.label_from_instance = lambda m: f'{m.nombre} · {m.ip_principal}' if m.ip_principal_id else m.nombre


def _pagina(request, formulario, ajustes):
    # la página no está en el menú: se marca Ajustes, de donde se llega. Con lo quitado en «Elegir qué va a Nagios»
    quitadas = {campo: getattr(ajustes, campo) for campo in ('nagios_puertos', 'nagios_snmp', 'nagios_certificados',
                                                              'nagios_urls')}
    return render(request, 'nucleo/nagios.html', {'titulo': TITULO, 'form': formulario, 'menu_clave': 'ajustes',
                                                   'cuentas': cuentas(), 'van': quitadas})


@require_GET
@login_required
@permission_required(PERMISOS, raise_exception=True)
def nagios(request):
    # el servidor de la última descarga, ya puesto (se puede cambiar)
    ajustes = Ajustes.actuales()
    return _pagina(request, NagiosFormulario(initial={'servidor': ajustes.nagios_servidor_id}), ajustes)


@require_POST
@login_required
@permission_required(PERMISOS, raise_exception=True)
def descargar(request):
    formulario = NagiosFormulario(request.POST)
    ajustes = Ajustes.actuales()
    if not formulario.is_valid():
        return _pagina(request, formulario, ajustes)
    servidor = formulario.cleaned_data['servidor']
    # el servidor elegido se queda para la próxima vez
    if ajustes.nagios_servidor_id != (servidor.pk if servidor else None):
        ajustes.nagios_servidor = servidor
        ajustes.save(update_fields=['nagios_servidor'])
    ahora = timezone.localtime()
    exportacion = inventario.lee(servidor=servidor, raiz=request.build_absolute_uri('/').rstrip('/'),
                                 eleccion=Eleccion.guardada(ajustes))
    datos = escribe.comprimido(exportacion, ahora)
    registro.info('Exportar a Nagios: usuario=%r ip=%s servidor=%r equipos=%d webs=%d servicios=%d',
                  request.user.get_username(), ip_cliente(request), servidor.nombre if servidor else '',
                  exportacion.cuantas_maquinas, exportacion.cuantas_webs, len(exportacion.servicios))
    respuesta = HttpResponse(datos, content_type='application/zip')
    respuesta['Content-Disposition'] = content_disposition_header(True, escribe.nombre_del_zip(ahora))
    return respuesta
