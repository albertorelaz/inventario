"""
En el admin de Django (Administración → Usuarios y permisos): el registro de accesos, solo para mirarlo, y el doble
factor de cada cuenta, que un superusuario puede quitar (a quien pierde el móvil: al entrar, ya solo le pide la
contraseña y puede volver a activarlo). Quitarlo va al registro de la aplicación, con quién lo quitó.
"""
from django.contrib import admin

from .models import Acceso, DobleFactor


@admin.register(Acceso)
class AccesoAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'usuario', 'ip', 'correcto', 'navegador')
    list_filter = ('correcto',)
    search_fields = ('usuario', 'ip')
    date_hierarchy = 'fecha'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DobleFactor)
class DobleFactorAdmin(admin.ModelAdmin):
    """Solo los superusuarios lo ven y lo quitan (borrar la fila). Ni el secreto ni los códigos salen nunca."""
    list_display = ('usuario', 'activo', 'activado', 'codigos_que_quedan')
    list_filter = ('activo',)
    search_fields = ('usuario__username',)
    fields = ('usuario', 'activo', 'activado')

    @admin.display(description='códigos de recuperación que quedan')
    def codigos_que_quedan(self, obj):
        return len(obj.codigos)

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def delete_model(self, request, obj):
        from .doble_factor import quita
        quita(obj.usuario, quien=f'el superusuario {request.user.get_username()!r} (admin)')

    def delete_queryset(self, request, queryset):
        from .doble_factor import quita
        for doble in queryset.select_related('usuario'):
            quita(doble.usuario, quien=f'el superusuario {request.user.get_username()!r} (admin)')
