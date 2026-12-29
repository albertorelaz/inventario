from django.contrib import admin
from django.contrib.auth import views as auth
from django.shortcuts import redirect
from django.urls import include, path, reverse
from django.utils.http import urlencode
from django.views.generic import RedirectView

from accesos import vistas as doble_factor
from nucleo.acceso import CambiarContrasena, Entrar, primer_acceso
from nucleo.busqueda import buscar
from nucleo.vistas import inicio

admin.site.site_header = 'Inventario · Administración'
admin.site.site_title = 'Inventario'
admin.site.index_title = 'Usuarios y permisos'


def entrar_en_el_admin(request):
    """/admin/login/ va a la página de entrar del inventario, con su bloqueo y su doble factor: la del admin de
    Django dejaría entrar solo con la contraseña. Después vuelve adonde iba (Entrar solo acepta páginas de aquí)."""
    return redirect(f"{reverse('login')}?{urlencode({'next': request.GET.get('next') or '/admin/'})}")


urlpatterns = [
    path('', inicio, name='inicio'),
    path('buscar/', buscar, name='buscar'),
    path('cuentas/login/', Entrar.as_view(), name='login'),
    path('cuentas/primer-acceso/', primer_acceso, name='primer_acceso'),
    path('cuentas/salir/', auth.LogoutView.as_view(), name='logout'),
    # con las plantillas del inventario: las de Django salen con la cabecera de su administración. Las cuentas del
    # dominio la cambian en el dominio: CambiarContrasena las manda a Inicio
    path('cuentas/contrasena/', CambiarContrasena.as_view(
        template_name='nucleo/contrasena.html', extra_context={'titulo': 'Cambiar mi contraseña'}), name='password_change'),
    path('cuentas/contrasena/hecho/', auth.PasswordChangeDoneView.as_view(
        template_name='nucleo/contrasena_hecha.html', extra_context={'titulo': 'Contraseña cambiada'}),
        name='password_change_done'),
    # el código del doble factor después de la contraseña, y el de cada uno (accesos/vistas.py)
    path('cuentas/segundo-factor/', doble_factor.segundo_factor, name='segundo_factor'),
    path('cuentas/doble-factor/', doble_factor.mi_doble_factor, name='doble_factor'),
    path('cuentas/doble-factor/activar/', doble_factor.activar, name='doble_factor_activar'),
    path('cuentas/doble-factor/codigos/', doble_factor.otros_codigos, name='doble_factor_codigos'),
    path('cuentas/doble-factor/quitar/', doble_factor.quitar, name='doble_factor_quitar'),
    path('admin/login/', entrar_en_el_admin),
    # la del admin, a la de arriba: la contraseña actual mala cuenta para el bloqueo (CambiarContrasena)
    path('admin/password_change/', RedirectView.as_view(pattern_name='password_change')),
    path('admin/', admin.site.urls),
    path('red/', include('red.urls')),
    path('maquinas/', include('maquinas.urls')),
    path('ubicaciones/', include('ubicaciones.urls')),
    path('personas/', include('personas.urls')),
    path('aplicaciones/', include('aplicaciones.urls')),
    path('licencias/', include('licencias.urls')),
    path('certificados/', include('certificados.urls')),
    path('perifericos/', include('perifericos.urls')),
    path('prestamos/', include('prestamos.urls')),
    path('escaner/', include('escaner.urls')),
    path('conexiones/', include('conexiones.urls')),
    path('descubrimiento/', include('descubrimiento.urls')),
    path('importar/', include('importacion.urls')),
    path('sondas/', include('sondas.urls')),
    path('', include('nucleo.urls')),
]
