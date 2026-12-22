from django.urls import path

from red.models import DireccionIP, Segmento

from . import exportar, vistas

app_name = 'escaner'

urlpatterns = [
    path('', vistas.escaner, name='escaner'),
    path('conflictos/', vistas.conflictos, name='conflictos'),
    path('lecturas-snmp/', vistas.lecturas_snmp, name='lecturas_snmp'),
    path('lecturas-snmp/exportar/', vistas.lecturas_snmp_exportar, name='lecturas_snmp_exportar'),
    path('lecturas-snmp/<int:pk>/confirmar-destino/', vistas.confirmar_destino, name='confirmar_destino'),
    path('avisos/<int:pk>/revisado/', vistas.revisar_aviso, name='aviso_revisar'),
    path('avisos/revisados/', vistas.revisar_avisos, name='avisos_revisar'),
    path('conflictos/revisado/', vistas.revisar_conflicto, name='conflicto_revisar'),
    path('segmentos/<int:pk>/avisos/', vistas.SegmentoAvisos.as_view(model=Segmento), name='segmento_avisos'),
    path('segmentos/<int:pk>/conflictos/', vistas.SegmentoConflictos.as_view(model=Segmento), name='segmento_conflictos'),
    path('segmentos/<int:pk>/cambios/', vistas.SegmentoCambios.as_view(model=Segmento), name='segmento_cambios'),
    path('ips/<int:pk>/historico/', vistas.IPHistorico.as_view(model=DireccionIP), name='ip_historico'),
    path('ips/<int:pk>/avisos/', vistas.IPAvisos.as_view(model=DireccionIP), name='ip_avisos'),
    # las descargas (CSV o Excel: ?formato=csv|xlsx); la IP o el segmento, en la dirección (si no existe, 404)
    path('historico/exportar/', exportar.historico_todo, name='historico_exportar'),
    path('segmentos/<int:pk>/historico/exportar/', exportar.historico_segmento, name='segmento_historico_exportar'),
    path('ips/<int:pk>/historico/exportar/', exportar.historico_ip, name='ip_historico_exportar'),
    path('avisos/exportar/', exportar.avisos_todos, name='avisos_exportar'),
    path('segmentos/<int:pk>/avisos/exportar/', exportar.avisos_segmento, name='segmento_avisos_exportar'),
    path('ips/<int:pk>/avisos/exportar/', exportar.avisos_ip, name='ip_avisos_exportar'),
    path('conflictos/revisados/exportar/', exportar.conflictos_revisados_todos, name='conflictos_revisados_exportar'),
    path('conflictos/ips/exportar/', exportar.ips_en_conflicto_todas, name='ips_en_conflicto_exportar'),
    path('cobertura/exportar/', exportar.cobertura, name='cobertura_exportar'),
]
