from django.urls import path

from . import vistas, vistas_auditoria

app_name = 'importacion'

urlpatterns = [
    path('', vistas.inicio, name='inicio'),
    path('plantillas/', vistas.todas_las_plantillas, name='plantillas'),
    path('plantillas/<slug:clave>/', vistas.plantilla, name='plantilla'),
    path('plantillas/<slug:clave>/csv/', vistas.plantilla_csv, name='plantilla_csv'),
    path('subir/', vistas.subir, name='subir'),
    path('importaciones/', vistas.Lista.as_view(), name='lista'),
    path('importaciones/exportar/', vistas.exportar, name='exportar'),
    path('<int:pk>/', vistas.revision, name='revision'),
    path('<int:pk>/importar/', vistas.importar, name='importar'),
    path('<int:pk>/modo/', vistas.modo, name='modo'),
    path('<int:pk>/ignorar/', vistas.ignorar, name='ignorar'),
    path('<int:pk>/descartar/', vistas.descartar, name='descartar'),
    path('<int:pk>/errores/', vistas.errores, name='errores'),
    path('<int:pk>/progreso/', vistas.progreso, name='progreso'),
    path('<int:pk>/revisar/', vistas.revisar, name='revisar'),
    path('<int:pk>/parar/', vistas.parar, name='parar'),
    path('<int:pk>/revision/descargar/', vistas.revision_descargar, name='revision_descargar'),
    path('<int:pk>/resultado/descargar/', vistas.resultado_descargar, name='resultado_descargar'),
    # el software instalado de las máquinas, del fichero de una auditoría
    path('auditoria/', vistas_auditoria.inicio, name='auditoria'),
    path('auditoria/<int:pk>/', vistas_auditoria.revision, name='auditoria_revision'),
    path('auditoria/<int:pk>/importar/', vistas_auditoria.importar, name='auditoria_importar'),
    path('auditoria/<int:pk>/descargar/', vistas_auditoria.descargar, name='auditoria_descargar'),
]
