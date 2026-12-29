from django.urls import path

from . import api, vistas

app_name = 'sondas'

urlpatterns = [
    path('', vistas.lista, name='lista'),
    path('alta/', vistas.alta, name='alta'),
    path('<int:pk>/', vistas.ficha, name='ficha'),
    path('<int:pk>/editar/', vistas.editar, name='editar'),
    path('<int:pk>/token/', vistas.cambiar_token, name='token'),
    path('<int:pk>/revocar/', vistas.revocar, name='revocar'),
    path('<int:pk>/borrar/', vistas.borrar, name='borrar'),
    # lo que piden las sondas, con su token y sin sesión (sondas/api.py; el proxy le pone sus topes)
    path('api/configuracion/', api.configuracion, name='api_configuracion'),
    path('api/informe/', api.informe, name='api_informe'),
]
