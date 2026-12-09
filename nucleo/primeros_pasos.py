"""
Primeros pasos: lo que conviene hacer al instalar el inventario, en Inicio. Lo ve quien puede cambiar los Ajustes,
hasta que está todo hecho o lo oculta (se vuelve a sacar en Ajustes). Cada paso se da por hecho mirando los datos:
no hay que marcar nada.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import permission_required
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from .ajustes import leidos       # los de la petición: Inicio ya los ha leído para pintar la página
from .models import Ajustes


def pasos():
    from escaner.models import EstadoSegmento
    from maquinas.models import Maquina
    from personas.models import Contacto
    from red.models import Segmento
    from ubicaciones.models import Sede

    from .dominio import activo as dominio_activo
    from .ficha import url_de
    importar = reverse('importacion:inicio')
    return [
        {'titulo': 'El nombre y el logo de tu organización',
         'texto': 'En Ajustes. Salen arriba a la izquierda y en el título de cada página.',
         'hecho': bool(leidos().nombre), 'url': reverse('nucleo:ajustes'), 'boton': 'Ajustes'},
        {'titulo': 'Las sedes',
         'texto': 'Dónde está cada cosa: las sedes y, dentro, sus ubicaciones (CPD, plantas, armarios...).',
         'hecho': Sede.objects.exists(), 'url': url_de(Sede, 'lista'), 'boton': 'Sedes'},
        {'titulo': 'Los segmentos de red',
         'texto': 'Con sus rangos DHCP o reservados. Se pueden importar desde Excel o CSV.',
         'hecho': Segmento.objects.exists(), 'url': url_de(Segmento, 'lista'), 'boton': 'Segmentos'},
        {'titulo': 'Las personas',
         'texto': 'Para saber de quién es cada equipo. Mejor antes que las máquinas: así se asignan al importarlas.',
         'hecho': Contacto.objects.exists(), 'url': importar, 'boton': 'Importar'},
        {'titulo': 'Las máquinas',
         'texto': 'Cada categoría (portátiles, servidores, switches...) tiene su plantilla de Excel. Revisa antes '
                  'las categorías: son las del menú.',
         'hecho': Maquina.objects.exists(), 'url': importar, 'boton': 'Importar'},
        {'titulo': 'El escáner',
         'texto': 'Arranca en el servidor con COMPOSE_PROFILES=descubrimiento y revisa cada 5 minutos (o los de '
                  'Ajustes) los segmentos que tienen marcado «Escanear».',
         'hecho': EstadoSegmento.objects.filter(ultimo_ok__isnull=False).exists(),
         'url': url_de(Segmento, 'lista'), 'boton': 'Segmentos'},
        {'titulo': 'Las cuentas de tus compañeros',
         'texto': ('Con el dominio activado, cada compañero entra con su usuario del dominio y su cuenta se crea '
                   'sola, en «Solo lectura»: el permiso de edición se lo das en Ajustes → Dominio.' if dominio_activo()
                   else 'Que entren con su usuario del dominio (Ajustes → Dominio) o, en Administración → Usuarios, '
                        'cada una con su grupo de permisos: «Solo lectura» o «Uso diario».'),
         'hecho': get_user_model().objects.count() > 1, 'url': reverse('nucleo:dominio'),
         'boton': 'Dominio'},
    ]


def para(request):
    """Lo que necesita Inicio, o None si no se enseñan (no puede cambiar los Ajustes, oculto o todo hecho)."""
    if not request.user.has_perm('nucleo.change_ajustes') or not leidos().primeros_pasos:
        return None
    lista = pasos()
    hechos = sum(p['hecho'] for p in lista)
    return None if hechos == len(lista) else {'pasos': lista, 'hechos': hechos}


@require_POST
@permission_required('nucleo.change_ajustes', raise_exception=True)
def ocultar(request):
    ajustes = Ajustes.actuales()
    ajustes.primeros_pasos = False
    ajustes.save()
    return redirect('inicio')
