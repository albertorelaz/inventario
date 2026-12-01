from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import include, path

from nucleo.acceso import CambiarContrasena, Entrar, primer_acceso
from nucleo.busqueda import buscar
from nucleo.vistas import inicio

admin.site.site_header = 'Inventario · Administración'
admin.site.site_title = 'Inventario'
admin.site.index_title = 'Usuarios y permisos'

urlpatterns = [
    path('', inicio, name='inicio'),
    path('buscar/', buscar, name='buscar'),
    path('cuentas/login/', Entrar.as_view(), name='login'),
    path('cuentas/primer-acceso/', primer_acceso, name='primer_acceso'),
    path('cuentas/salir/', auth.LogoutView.as_view(), name='logout'),
    # con las plantillas del inventario: las de Django salen con la cabecera de su administración. Las cuentas de la red
    # (LDAP) la cambian en la red: CambiarContrasena las manda a Inicio
    path('cuentas/contrasena/', CambiarContrasena.as_view(
        template_name='nucleo/contrasena.html', extra_context={'titulo': 'Cambiar mi contraseña'}), name='password_change'),
    path('cuentas/contrasena/hecho/', auth.PasswordChangeDoneView.as_view(
        template_name='nucleo/contrasena_hecha.html', extra_context={'titulo': 'Contraseña cambiada'}),
        name='password_change_done'),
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
    path('', include('nucleo.urls')),
]
