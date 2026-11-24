from django.urls import path

from . import vistas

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
]
