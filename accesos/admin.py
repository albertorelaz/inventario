"""El registro de accesos en el admin de Django (Administración → Usuarios y permisos), solo para mirarlo."""
from django.contrib import admin

from .models import Acceso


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
