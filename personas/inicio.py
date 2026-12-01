"""Lo de las personas en Inicio (nucleo/pendientes.py): la tarjeta «Personas que se van con cosas»."""
from django.db.models import F

from nucleo.ficha import url_de
from nucleo.tarjetas import TOPE, puede_ver, ver_las

from . import lo_suyo
from .models import Contacto


def se_van_con_cosas(peticion):
    """Las personas que se van (lo_suyo.se_van: ya no están o su fecha de baja ya pasó o llega dentro de los días de
    aviso) y todavía tienen máquinas, periféricos, préstamos, líneas móviles o licencias, por su fecha de baja: las
    TOPE primeras, cada una con lo que tiene en números (enlazados a su lista), y «Ver las N» a la lista de personas.
    Solo a quien puede ver personas, y solo cuenta lo que la cuenta puede ver. No sale si no hay ninguna."""
    if not puede_ver(peticion, Contacto):
        return None
    que = lo_suyo.visibles(peticion)
    qs = lo_suyo.con_cosas(Contacto.objects.filter(lo_suyo.se_van()), peticion)
    n = qs.count() if que else 0
    if not n:
        return None
    filas = []
    for c in qs.order_by(F('fecha_baja').asc(nulls_last=True), 'nombre', 'pk')[:TOPE]:
        cosas = [{'texto': t.texto, 'n': getattr(c, f'n_{t.clave}'), 'url': t.url(c)} for t in que]
        filas.append({'c': c, 'cosas': [x for x in cosas if x['n']]})
    return {'plantilla': 'personas/inc/inicio_se_van.html', 'filas': filas, 'n': n, 'mas': max(0, n - TOPE),
            'ver': ver_las(Contacto, n), 'url': f'{url_de(Contacto, "lista")}?activo=todas&se_van=true'}


TARJETAS = [se_van_con_cosas]
